# bot/services/okx.py
"""OKX v5 REST client (async, aiohttp) — USDT perpetual swap.

Auth: OK-ACCESS-KEY / OK-ACCESS-SIGN / OK-ACCESS-TIMESTAMP / OK-ACCESS-PASSPHRASE.
sign = Base64(HMAC-SHA256(secret, timestamp + method + requestPath + body))
timestamp ISO 8601 ms. Demo trading = header x-simulated-trading: 1.

Docs: https://www.okx.com/docs-v5/en/
Base: https://www.okx.com (satu domain untuk live & demo)

Output dinormalisasi ke shape yang dipakai handlers (symbol "SOLUSDT",
ticker.lastPrice/turnover24h, posisi side "long"/"short" + size dalam
SATUAN KOIN, wallet coin[].walletBalance) supaya seluruh pipeline
trading gak perlu tahu ganti exchange.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from bot.services.dns_over_tls import make_resolver

logger = logging.getLogger(__name__)

BASE_URL = "https://www.okx.com"

# interval menit (gaya lama) -> bar OKX
_INTERVAL_MAP = {"1": "1m", "3": "3m", "5": "5m", "15": "15m", "30": "30m",
                 "60": "1H", "120": "2H", "240": "4H"}


class OKXError(Exception):
    """Raised when the API answers with code != "0" or transport fails."""


def sym2inst(symbol: str) -> str:
    """SOLUSDT -> SOL-USDT-SWAP"""
    s = symbol.upper().replace("-SWAP", "")
    if s.endswith("USDT"):
        return s[:-4] + "-USDT-SWAP"
    return s + "-USDT-SWAP"


def inst2sym(inst_id: str) -> str:
    """SOL-USDT-SWAP -> SOLUSDT"""
    return inst_id.upper().replace("-USDT-SWAP", "USDT").replace("-", "")


class OKXClient:
    def __init__(
        self,
        api_key: str,
        secret_key: str,
        passphrase: str = "",
        testnet: bool = True,
        session: Optional[aiohttp.ClientSession] = None,
        timeout: float = 15.0,
        dot_dns_host: str = "",
    ):
        self.api_key = (api_key or "").strip()
        self.secret_key = (secret_key or "").strip()
        self.passphrase = (passphrase or "").strip()
        self.testnet = testnet
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._lock = asyncio.Lock()
        self._dot_resolver = make_resolver(dot_dns_host or "")
        self._inst_cache: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------ auth
    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def _sign(self, ts: str, method: str, path: str, body: str) -> str:
        msg = (ts + method + path + body).encode("utf-8")
        mac = hmac.new(self.secret_key.encode("utf-8"), msg, hashlib.sha256)
        return base64.b64encode(mac.digest()).decode("utf-8")

    async def _ensure_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector_kwargs: Dict[str, Any] = {}
            if self._dot_resolver:
                connector_kwargs["resolver"] = self._dot_resolver
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                connector=aiohttp.TCPConnector(**connector_kwargs),
            )
        return self._session

    async def _request(
        self, method: str, path: str, params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None, signed: bool = False,
    ) -> List[Dict[str, Any]]:
        from urllib.parse import urlencode
        url = BASE_URL + path
        query = ""
        if params:
            query = urlencode({k: v for k, v in params.items() if v is not None})
            if query:
                url += "?" + query
        payload = json.dumps(body, separators=(",", ":"), sort_keys=True) if body else ""
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if signed:
            if not (self.api_key and self.secret_key and self.passphrase):
                raise OKXError("OKX_API_KEY / OKX_SECRET_KEY / OKX_PASSPHRASE belum diisi di .env")
            ts = self._timestamp()
            request_path = path + ("?" + query if query else "")
            headers.update({
                "OK-ACCESS-KEY": self.api_key,
                "OK-ACCESS-SIGN": self._sign(ts, method.upper(), request_path, payload),
                "OK-ACCESS-TIMESTAMP": ts,
                "OK-ACCESS-PASSPHRASE": self.passphrase,
            })
        if self.testnet:
            headers["x-simulated-trading"] = "1"

        session = await self._ensure_session()
        async with self._lock:
            async with session.request(
                method, url, headers=headers, data=payload if body else None,
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    raise OKXError(f"HTTP {resp.status}: {text[:200]}")
                data = json.loads(text)
        if str(data.get("code", "0")) != "0":
            raise OKXError(f"code={data.get('code')} msg={data.get('msg')}")
        return data.get("data", [])

    # ------------------------------------------------------------ instrument
    async def _instrument(self, symbol: str) -> Dict[str, Any]:
        if symbol in self._inst_cache:
            return self._inst_cache[symbol]
        rows = await self._request("GET", "/api/v5/public/instruments", params={
            "instType": "SWAP", "instId": sym2inst(symbol)})
        if not rows:
            raise OKXError(f"instrument {symbol} gak ketemu")
        d = rows[0]
        info = {
            "instId": d["instId"], "ctVal": float(d["ctVal"]),
            "ctValCcy": d.get("ctValCcy"), "lotSz": float(d["lotSz"]),
            "minSz": float(d["minSz"]), "tickSz": float(d["tickSz"]),
            "lever": float(d.get("lever") or 10),
        }
        self._inst_cache[symbol] = info
        return info

    # --------------------------------------------------------------- market
    async def get_klines(
        self, symbol: str, interval: str = "5", limit: int = 200,
        start: Optional[int] = None, end: Optional[int] = None,
        with_volume: bool = False,
    ) -> List[Tuple]:
        """Candles oldest-first: [(start_ms, open, high, low, close), ...]
        OKX max 300/request — limit di-clamp. with_volume=True menambah
        elemen ke-6 volume kontrak (r[5]); default tetap 5-tuple supaya
        pipeline trading yang unpack 5 nilai tidak berubah."""
        bar = _INTERVAL_MAP.get(str(interval),
                                f"{interval}m" if str(interval).isdigit() else str(interval))
        res = await self._request("GET", "/api/v5/market/candles", params={
            "instId": sym2inst(symbol), "bar": bar, "limit": min(limit, 300),
        })
        out = []
        for r in res:  # OKX: [ts, o, h, l, c, vol, ...] newest-first
            candle = (int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]))
            if with_volume:
                try:
                    vol = float(r[5])
                except (IndexError, TypeError, ValueError):
                    vol = 0.0
                candle = candle + (vol,)
            out.append(candle)
        out.reverse()
        return out

    async def get_tickers(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/api/v5/market/tickers", params={
            "instType": "SWAP"})
        out = []
        for t in res:
            sym = inst2sym(t["instId"])
            if symbol and sym != symbol.upper():
                continue
            last = float(t.get("last") or 0)
            open24 = float(t.get("open24h") or 0)
            vol_ccy = float(t.get("volCcy24h") or 0)  # kontrak*ctVal, base ccy
            out.append({
                "symbol": sym,
                "lastPrice": t.get("last"),
                "turnover24h": str(round(vol_ccy * last, 2)),  # ~USD
                "price24hPcnt": str(round((last - open24) / open24, 6)) if open24 else "0",
            })
        return out

    async def get_instruments(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/api/v5/public/instruments", params={
            "instType": "SWAP", "instId": sym2inst(symbol) if symbol else None})
        out = []
        for d in res:
            ctval = float(d["ctVal"])
            out.append({
                "symbol": inst2sym(d["instId"]),
                "instId": d["instId"],
                "ctVal": d["ctVal"], "ctValCcy": d.get("ctValCcy"),
                # min/step dalam SATUAN KOIN biar kompatibel dengan sizer
                "lotSizeFilter": {"minOrderQty": str(float(d["minSz"]) * ctval),
                                  "qtyStep": str(float(d["lotSz"]) * ctval)},
                "leverageFilter": {"maxLeverage": d.get("lever")},
                "tickSize": d["tickSz"],
            })
        return out

    # ---------------------------------------------------------------- trade
    def _coin_qty_to_sz(self, symbol: str, qty: float, inst: Dict[str, Any]) -> str:
        sz = qty / inst["ctVal"]
        step = inst["lotSz"]
        # epsilon: 0.59/0.01 = 58.9999... di float — tanpa +1e-9 floor
        # bakal motong 0.59 jadi 0.58
        sz = int((sz + 1e-9) / step) * step
        decimals = len(str(step).split(".")[-1]) if "." in str(step) else 0
        sz = round(sz, decimals)
        if sz < inst["minSz"]:
            raise OKXError(
                f"qty {qty} ({sz} kontrak) di bawah minSz {inst['minSz']} "
                f"({inst['minSz'] * inst['ctVal']} {inst.get('ctValCcy')})")
        return f"{sz:g}"

    async def place_order(
        self, symbol: str, side: str, qty: str,
        order_type: str = "Market", price: str = "",
        take_profit: str = "", stop_loss: str = "",
        order_link_id: str = "", reduce_only: bool = False,
    ) -> Dict[str, Any]:
        """side: Buy/Sell (diterjemahkan ke buy/sell). qty dalam SATUAN KOIN —
        dikonversi ke jumlah kontrak (sz) pakai ctVal/lotSz."""
        inst = await self._instrument(symbol)
        body: Dict[str, Any] = {
            "instId": inst["instId"], "tdMode": "cross",
            "side": "buy" if side.lower() == "buy" else "sell",
            "ordType": "market" if order_type.lower() != "limit" else "limit",
            "sz": self._coin_qty_to_sz(symbol, float(qty), inst),
        }
        if order_type.lower() == "limit":
            body["px"] = str(price)
        if reduce_only:
            body["reduceOnly"] = "true"
        if order_link_id:
            body["clOrdId"] = order_link_id
        if take_profit or stop_loss:
            algo = {}
            if take_profit:
                algo.update({"tpTriggerPx": str(take_profit), "tpOrdPx": "-1"})
            if stop_loss:
                algo.update({"slTriggerPx": str(stop_loss), "slOrdPx": "-1"})
            body["attachAlgoOrds"] = [algo]
        rows = await self._request("POST", "/api/v5/trade/order", body=body, signed=True)
        return rows[0] if rows else {}

    async def get_positions(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/api/v5/account/positions", params={
            "instType": "SWAP", "instId": sym2inst(symbol) if symbol else None,
        }, signed=True)
        out = []
        for p in res:
            pos = float(p.get("pos") or 0)
            if pos == 0:
                continue
            inst = await self._instrument(inst2sym(p["instId"]))
            side = "long"
            if p.get("posSide") == "short" or pos < 0:
                side = "short"
            out.append({
                "symbol": inst2sym(p["instId"]),
                "side": side,
                "size": str(abs(pos) * inst["ctVal"]),  # satuan koin
                "avgPrice": p.get("avgPx"),
                "curRealisedPnl": p.get("upl"),  # PnL live (unrealized)
                "updatedTime": p.get("uTime"),
                "leverage": p.get("lever"),
            })
        return out

    async def get_wallet_balance(self, coin: Optional[str] = None) -> List[Dict[str, Any]]:
        res = await self._request("GET", "/api/v5/account/balance", params={
            "ccy": coin or "USDT"}, signed=True)
        out = []
        for acc in res:
            coins = []
            for d in acc.get("details", []):
                coins.append({
                    "coin": d.get("ccy"),
                    "walletBalance": d.get("cashBal") or d.get("eq"),
                    "equity": d.get("eq"),
                })
            out.append({"accountType": acc.get("accountLevel", "UNIFIED"),
                        "coin": coins})
        return out

    async def set_leverage(self, symbol: str, leverage: int) -> Dict[str, Any]:
        inst = await self._instrument(symbol)
        rows = await self._request("POST", "/api/v5/account/set-leverage", body={
            "instId": inst["instId"], "lever": str(int(leverage)),
            "mgnMode": "cross",
        }, signed=True)
        return rows[0] if rows else {}

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
